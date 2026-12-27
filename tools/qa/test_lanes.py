"""Offline tests of lanes.py's file helpers (no game, no Windows): python3 -I tools/qa/test_lanes.py

T2_TEST_DIR points at a temporary folder that plays the lanes; nothing outside it is touched except
results/lanes/, which keep_evidence writes to (the test redirects RESULTS too)."""
import contextlib, glob, io, json, os, re, shutil, subprocess, sys, tempfile, unittest

TMP = tempfile.mkdtemp()
os.environ['T2_TEST_DIR'] = TMP
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lanes   # noqa: E402

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'mod', 'src')


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', newline='') as f:
        f.write(text)


class Lanes(unittest.TestCase):
    def setUp(self):
        self.lane = os.path.join(TMP, 'host')
        shutil.rmtree(self.lane, ignore_errors=True)
        self.results = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.results, True)
        self.old_results, lanes.RESULTS = lanes.RESULTS, self.results
        self.addCleanup(setattr, lanes, 'RESULTS', self.old_results)
        write(f'{self.lane}/T2MPFix.ini', '[T2MPFix]\nsend_fix=1\nrecv_fix=1\nsteer_fix=1\ntelemetry=1\n'
                                         'damage_fix=0\n[qa]\nenable=1\n')
        write(f'{self.lane}/dinput.dll', 'dll bytes')
        write(f'{self.lane}/cam_mod.ini', ';comment\r\nfm_path .\\FMs\r\nfm t2mpfix_test\r\n')
        write(f'{self.lane}/FMs/t2mpfix_test/miss1.mis', 'm1')
        write(f'{self.lane}/FMs/t2mpfix_test/strings/missflag.str', 'flags')

    def test_exit_state(self):
        head = '[ 1.0] T2MPFix 0.3 on Thief2MP 1.29\n[ 2.0] send_fix: forced sends 4\n'
        self.assertIsNone(lanes.exit_state(''))
        self.assertIsNone(lanes.exit_state(head))                                   # killed: no exit line
        self.assertEqual(lanes.exit_state(head + '[ 3.0] exit: frames 1, netsim delayed 0 dropped 0\n'), 'exit')
        self.assertEqual(lanes.exit_state(head + '[ 3.0] exit: frames 1, netsim delayed 0 dropped 0; process exit '
                                                 '(7 hooks, pinned)\n'), 'process exit')
        self.assertEqual(lanes.exit_state(head + '[ 3.0] exit: frames 1, netsim delayed 0 dropped 0; UNSAFE: unloaded '
                                                 'by FreeLibrary while hooks lead into it (7 hooks, not pinned)\n'),
                         'UNSAFE')
        self.assertEqual(lanes.exit_state(head + '[ 3.0] exit: frames 0, netsim delayed 0 dropped 0; unloaded by '
                                                 'FreeLibrary, nothing hooked (0 hooks, pinned)\n'), 'unloaded')
        # the last exit line counts; a fix's own line mentioning "exit" doesn't
        self.assertEqual(lanes.exit_state('[ 1.0] exit: frames 1; UNSAFE: x\n[ 2.0] exit: frames 2; process exit (1 '
                                          'hooks, pinned)\n'), 'process exit')
        self.assertIsNone(lanes.exit_state('[ 1.0] qa: cmd quit_game; exit soon\n'))

    def test_exit_state_only_the_dll_line(self):
        ok = '[ 1.0] exit: frames 1, netsim delayed 0 dropped 0; process exit (7 hooks, pinned)\n'
        self.assertEqual(lanes.exit_state(ok + '[ 2.0] qa: cmd echo exit: soon\n'), 'process exit')
        self.assertEqual(lanes.exit_state(ok + '[ 2.0] exiting\n'), 'process exit')

    def test_exit_state_last_line_decides_even_after_a_safe_one(self):
        log = ('[ 1.0] exit: frames 1, netsim delayed 0 dropped 0; process exit (7 hooks, pinned)\n'
               '[ 2.0] exit: frames 2, netsim delayed 0 dropped 0; UNSAFE: unloaded by FreeLibrary while hooks lead '
               'into it (7 hooks, not pinned)\n')
        self.assertEqual(lanes.exit_state(log), 'UNSAFE')

    def test_exit_state_contract_with_the_dll(self):
        """main.c's exit format with each of fixes.h's detach_note strings must parse to the matching state."""
        main = open(os.path.join(SRC, 'main.c')).read()
        fixes = open(os.path.join(SRC, 'fixes.h')).read()
        fmt = re.search(r'logf_\("(exit: [^"]*)"', main).group(1)
        body = fixes[fixes.index('detach_note'):]
        notes = re.findall(r'"([^"]+)"', body[:body.index('}')])
        self.assertEqual(len(notes), 3, notes)
        want = {'process exit': 'process exit', 'UNSAFE': 'UNSAFE', 'unloaded': 'unloaded'}
        for note in notes:
            exp = next((v for k, v in want.items() if note.startswith(k)), None)
            self.assertIsNotNone(exp, f'unknown detach_note {note!r}')
            line = '[ 9.0] ' + fmt.replace('%u', '1').replace('%d', '7').replace('%s', note, 1).replace('%s', 'pinned')
            self.assertEqual(lanes.exit_state(line + '\n'), exp, line)

    def _fake_quit(self, running, log):
        self.addCleanup(setattr, lanes, 'pid_of', lanes.pid_of)
        self.addCleanup(setattr, lanes, 'qa', lanes.qa)
        sent = []
        lanes.qa = lambda lane, cmd, wait=True: (sent.append((lane, cmd)), running.discard(lane))
        lanes.pid_of = lambda lane: 1234 if lane in running else None
        write(f'{self.lane}/T2MPFix.log', log)
        return sent

    def test_quit_games(self):
        sent = self._fake_quit({'host'}, '[ 1.0] exit: frames 1, netsim delayed 0 dropped 0; process exit (7 hooks, '
                                         'pinned)\n')
        self.assertTrue(lanes.quit_games('host'))
        self.assertEqual(sent, [('host', 'cmd quit_game')])
        self._fake_quit({'host'}, '[ 1.0] exit: frames 1, netsim delayed 0 dropped 0; UNSAFE: unloaded by FreeLibrary '
                                  'while hooks lead into it (7 hooks, not pinned)\n')
        self.assertFalse(lanes.quit_games('host'))

    def test_quit_games_nothing_running_fails(self):
        """A game that is gone before the quit (crashed, killed) is not a normal quit."""
        sent = self._fake_quit(set(), '')
        self.assertFalse(lanes.quit_games('host'))
        self.assertEqual(sent, [])

    def test_mode_of(self):
        self.assertEqual(lanes.mode_of({'send_fix': '1', 'recv_fix': '1', 'steer_fix': '1'}), 'fixed')
        self.assertEqual(lanes.mode_of({'send_fix': '0', 'recv_fix': '0', 'steer_fix': '0'}), 'stock')
        self.assertEqual(lanes.mode_of({'send_fix': '0', 'recv_fix': '1', 'steer_fix': '0'}), 'recv_only')
        self.assertEqual(lanes.mode_of({'send_fix': '1', 'recv_fix': '1', 'steer_fix': '0'}), 'custom')   # STEER=0
        on = {'send_fix': '1', 'recv_fix': '1', 'steer_fix': '1'}
        self.assertEqual([lanes.mode_of(dict(on, link_fix=v)) for v in '10'], ['fixed', 'custom'])                         # LINK=0
        self.assertEqual([lanes.mode_of({'steer_fix': '1', 'link_fix': v}) for v in '01'], ['steer_only', 'custom'])
        self.assertEqual(lanes.mode_of({'send_fix': '1', 'recv_fix': '0', 'steer_fix': '0'}), 'send_only')
        self.assertEqual(lanes.mode_of({'send_fix': '0', 'recv_fix': '0', 'steer_fix': '1'}), 'steer_only')
        self.assertEqual(lanes.mode_of({'recv_fix': '1'}), 'recv_only')       # a missing key reads as 0

    def test_lane_info(self):
        info = lanes.lane_info('host')
        self.assertEqual(info['mode'], 'fixed')
        self.assertEqual(info['ini']['damage_fix'], '0')
        self.assertEqual(info['fm'], 't2mpfix_test')
        self.assertEqual(info['dll_sha256'], lanes.sha256(f'{self.lane}/dinput.dll'))
        self.assertEqual(len(info['fm_sha256']), 64)
        h = info['fm_sha256']
        write(f'{self.lane}/FMs/t2mpfix_test/miss1.mis', 'm1 changed')
        self.assertNotEqual(lanes.lane_info('host')['fm_sha256'], h)         # content counts
        write(f'{self.lane}/cam_mod.ini', ';fm_path .\\FMs\n;fm TheDarkMansion\n')
        info = lanes.lane_info('host')
        self.assertIsNone(info['fm'])
        self.assertIsNone(info['fm_sha256'])

    def test_fm_sha256_ignores_what_the_game_writes(self):
        fm = f'{self.lane}/FMs/t2mpfix_test'
        write(f'{fm}/SHA256SUMS', f'{lanes.sha256(fm + "/miss1.mis")}  ./miss1.mis\n'
                                  f'{lanes.sha256(fm + "/strings/missflag.str")}  ./strings/missflag.str\n')
        h, extra = lanes.fm_sha256(fm)
        self.assertEqual(extra, [])
        write(f'{fm}/saves/current.sav', 'the game wrote this')        # not part of the build
        self.assertEqual(lanes.fm_sha256(fm), (h, ['saves/current.sav']))
        self.assertEqual(lanes.lane_info('host')['fm_sha256'], h)
        self.assertEqual(lanes.lane_info('host')['fm_extra_files'], ['saves/current.sav'])
        write(f'{fm}/miss1.mis', 'another build')                       # a listed file changed: another hash
        self.assertNotEqual(lanes.fm_sha256(fm)[0], h)
        write(f'{fm}/miss1.mis', 'm1')
        os.remove(f'{fm}/strings/missflag.str')                          # a listed file missing: another hash
        self.assertNotEqual(lanes.fm_sha256(fm)[0], h)

    def test_tree_sha256_names_count(self):
        a, b = tempfile.mkdtemp(), tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, a)
        self.addCleanup(shutil.rmtree, b)
        write(f'{a}/x/one', 'same')
        write(f'{b}/y/one', 'same')
        self.assertNotEqual(lanes.tree_sha256(a), lanes.tree_sha256(b))
        write(f'{b}/x/one', 'same')
        os.remove(f'{b}/y/one')
        self.assertEqual(lanes.tree_sha256(a), lanes.tree_sha256(b))

    def test_keep_evidence(self):
        self.assertIsNone(lanes.keep_evidence('host'))                        # nothing to keep
        write(f'{self.lane}/qa_status.txt', 'status')
        self.assertIsNone(lanes.keep_evidence('host'))                        # a status file alone isn't a run
        write(f'{self.lane}/T2MPFix.log', 'T2MPFix 0.3\n')
        write(f'{self.lane}/T2MPFix_tel.csv', 'L,1,2,3,4,5,6\n')
        write(f'{self.lane}/crash.dmp', 'dump')
        kept = lanes.keep_evidence('host')
        self.assertTrue(kept.startswith(os.path.join(self.results, 'lanes')))
        self.assertTrue(os.path.basename(kept).endswith('_host'))
        self.assertEqual(sorted(os.listdir(kept)), ['T2MPFix.log', 'T2MPFix_tel.csv', 'crash.dmp', 'meta.json',
                                                    'qa_status.txt'])
        for fn in lanes.EVIDENCE:
            self.assertFalse(os.path.exists(f'{self.lane}/{fn}'), fn)           # moved, so setup has nothing to delete
        meta = json.load(open(os.path.join(kept, 'meta.json')))
        self.assertEqual(meta['host']['mode'], 'fixed')
        self.assertEqual(meta['host']['fm'], 't2mpfix_test')
        # a second run with the same file time gets its own folder
        write(f'{self.lane}/T2MPFix.log', 'again\n')
        os.utime(f'{self.lane}/T2MPFix.log', (os.path.getmtime(os.path.join(kept, 'T2MPFix.log')),) * 2)
        kept2 = lanes.keep_evidence('host')
        self.assertNotEqual(kept, kept2)
        self.assertEqual(open(os.path.join(kept, 'T2MPFix.log')).read(), 'T2MPFix 0.3\n')


    # ---- item 2b: verify what ran ----
    LOG = ('[ 1.0] T2MPFix 0.3 on Thief2MP 1.29, base 00400000; telemetry=1 qa=1 hooks=31\n'
           '[ 1.1] send_fix: on\n[ 1.2] recv_fix: on\n[ 1.3] steer_fix: on\n'
           '[ 1.4] max_players: off in T2MPFix.ini (stock cap)\n'
           '[ 1.5] hook damage_filter  0x44bce0: MH_OK, trampoline 03310fe0 protect 0x40\n[ 1.6] damage_fix: on\n'
           '[ 1.7] active: send_fix recv_fix steer_fix link_fix damage_fix\n'
           '[ 1.8] hook ghost_frame    0x5516e0: MH_OK, trampoline 03310fc0 protect 0x40\n'
           + ''.join(f'[ 1.9] hook {h:14s} 0x5526f0: MH_OK, trampoline 03310f40 protect 0x40\n' for h in lanes.NET_HOOKS) +
           '[ 2.0] netsim: delay 150 ms, jitter +-75 ms, loss 10%, seed 7, in order\n'
           '[ 2.1] qa: game window 001305ee subclassed\n')
    NET_INI = {'send_fix': '1', 'recv_fix': '1', 'steer_fix': '1', 'link_fix': '1', 'max_players': '0', 'damage_fix': '1',
               'net_delay_ms': '150', 'net_jitter_ms': '75', 'net_loss_pct': '10', 'net_seed': '7'}

    def test_parse_netsim(self):
        self.assertIsNone(lanes.parse_netsim(''))
        self.assertIsNone(lanes.parse_netsim(None))
        self.assertEqual(lanes.parse_netsim('60,30,2'), (60, 30, 2, 1))
        self.assertEqual(lanes.parse_netsim('150,75,10,7'), (150, 75, 10, 7))
        for bad in ('150', '150,75', '1,2,3,4,5', '150,75,x', '150,-75,10', '1.5,2,3', '1,2,101', '1,,3'):
            with self.assertRaises(ValueError, msg=bad):
                lanes.parse_netsim(bad)

    def _fake_root(self):
        """lanes.ROOT -> a temporary repo with a build DLL, the idle bot and the ps1 helpers; returns it."""
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        write(f'{root}/mod/build/dinput.dll', 'the build')
        write(f'{root}/tools/qa/bots/idle.txt', '0 mark idle\n')
        write(f'{root}/tools/qa/bots/walker.txt', '0 bind forward 2\n')
        for tool in ('place.ps1', 'shot.ps1', 'input.ps1', 'unfocus.ps1'):
            write(f'{root}/tools/win/{tool}', '#')
        self.addCleanup(setattr, lanes, 'ROOT', lanes.ROOT)
        lanes.ROOT = root
        return root

    def _env(self, **kv):
        keys = ('NETSIM', 'NET_REORDER', 'STEER', 'MAXP', 'DAMAGE', 'FM', 'KEEP')
        old = {k: os.environ.get(k) for k in keys}
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
                                 for k, v in old.items()])
        for k in keys:
            os.environ.pop(k, None)
        os.environ.update(kv)

    def test_setup_refuses_a_netsim_over_lanes_whose_link_fix_differs(self):
        self._fake_root()
        self._env(NETSIM='60,30,2', KEEP='0')
        os.makedirs(f'{TMP}/client1', exist_ok=True)
        before = open(f'{self.lane}/T2MPFix.ini').read()
        with self.assertRaisesRegex(ValueError, 'link_fix'):
            lanes.setup('fixed', 'host:idle', 'client1:walker:stock')
        self.assertEqual(open(f'{self.lane}/T2MPFix.ini').read(), before)
        lanes.setup('stock', 'host:idle', 'client1:walker')
        self._env(NETSIM='', KEEP='0')
        lanes.setup('fixed', 'host:idle', 'client1:walker:stock')

    def test_setup_bad_netsim_touches_no_lane(self):
        """1 or 2 NETSIM fields used to raise after the first lane's ini header (that lane without netsim, the
        others not set up at all). Now nothing is touched."""
        self._fake_root()
        self._env(NETSIM='150,75', KEEP='0')
        os.makedirs(f'{TMP}/client1', exist_ok=True)
        before = open(f'{self.lane}/T2MPFix.ini').read()
        write(f'{self.lane}/T2MPFix.log', 'old run\n')
        with self.assertRaises(ValueError):
            lanes.setup('fixed', 'host:idle', 'client1:idle')
        self.assertEqual(open(f'{self.lane}/T2MPFix.ini').read(), before)
        self.assertEqual(open(f'{self.lane}/dinput.dll').read(), 'dll bytes')
        self.assertTrue(os.path.exists(f'{self.lane}/T2MPFix.log'))
        for args in (('nosuchmode', 'host:idle'), ('fixed', 'host:nosuchbot'), ('fixed', 'host'),
                     ('fixed', 'nosuchlane:idle')):
            self._env(KEEP='0')
            with self.assertRaises((KeyError, ValueError), msg=args):
                lanes.setup(*args)
            self.assertEqual(open(f'{self.lane}/T2MPFix.ini').read(), before, args)

    def _ran_lane(self, mode='fixed', log=None, **env):
        """The host lane as setup leaves it plus a log; returns check_ran's result."""
        self._fake_root()
        self._env(KEEP='0', **env)
        lanes.setup(mode, 'host:idle')
        write(f'{self.lane}/T2MPFix.log', self.LOG if log is None else log)
        return lanes.check_ran(mode, 'host:idle')

    def test_check_ran(self):
        self.assertTrue(self._ran_lane(NETSIM='150,75,10,7'))
        self.assertEqual(lanes.lane_info('host')['netsim'], (150, 75, 10, 7))
        # the wrong DLL in the lane (a copy that failed at setup leaves the old one)
        write(f'{self.lane}/dinput.dll', 'an old build')
        self.assertFalse(lanes.check_ran('fixed', 'host:idle'))
        # an ini that isn't what these arguments ask for (another mode, no netsim)
        self.assertTrue(self._ran_lane(NETSIM='150,75,10,7'))
        self._env(KEEP='0')
        self.assertFalse(lanes.check_ran('fixed', 'host:idle'))
        self._env(KEEP='0', NETSIM='150,75,10,7')
        self.assertFalse(lanes.check_ran('stock', 'host:idle'))
        # no log
        os.remove(f'{self.lane}/T2MPFix.log')
        self.assertFalse(lanes.check_ran('fixed', 'host:idle'))

    def test_log_problems(self):
        ini, log = dict(self.NET_INI), self.LOG
        self.assertEqual(lanes.log_problems(log, ini), [])
        mutants = {
            'no netsim line': log.replace('[ 2.0] netsim:', '[ 2.0] other:'),
            'other netsim values': log.replace('seed 7', 'seed 1'),
            'reordered, not asked for': log.replace('in order', 'REORDERED (stress)'),
            'a netsim line of a DLL before item 9a': log.replace(', in order', ''),
            'fewer fixes active': log.replace('active: send_fix recv_fix', 'active: send_fix'),
            'stock game': re.sub(r'active:.*', 'active: none (stock game)', log),
            'signature mismatch': log + '[ 3.0] hook send 0x554d40: signature mismatch, not hooked\n',
            'hook failed': log + '[ 3.0] recv_fix: hook failed, off\n',
            'bot missing': log + '[ 3.0] bot: cannot open bot_host.txt\n',
            'no subclass': log.replace('subclassed', 'not yet'),
            'two active lines': log + '[ 3.0] active: send_fix\n',
        }
        for name, m in mutants.items():
            self.assertTrue(lanes.log_problems(m, ini), name)
        for h in lanes.NET_HOOKS:
            self.assertTrue(lanes.log_problems(re.sub(rf'.*hook {h} .*\n', '', log), ini), f'no {h} hook')
            self.assertTrue(lanes.log_problems(re.sub(rf'(hook {h} +0x5526f0): MH_OK', r'\1: MH_ERROR_NOT_CREATED', log), ini))
        stress = dict(ini, net_reorder='1')
        self.assertTrue(lanes.log_problems(log, stress))                      # asked for, but in order
        self.assertEqual(lanes.log_problems(log.replace('in order', 'REORDERED (stress)'), stress), [])
        no_net = {k: v for k, v in ini.items() if not k.startswith('net_')}
        self.assertTrue(lanes.log_problems(log, no_net))                      # netsim the ini didn't ask for
        stock = {'send_fix': '0', 'recv_fix': '0', 'steer_fix': '0', 'link_fix': '0', 'max_players': '0', 'damage_fix': '1'}
        self.assertEqual(lanes.log_problems('[ 1] active: damage_fix\n[ 2] x subclassed\n', stock), [])
        self.assertEqual(lanes.log_problems('[ 1] active: none (stock game)\n[ 2] x subclassed\n',
                                            dict(stock, damage_fix='0')), [])
        self.assertEqual(lanes.log_problems('[ 1] active: max_players damage_fix\n[ 2] subclassed\n',
                                            dict(stock, max_players='8')), [])

    def test_quit_games_netsim_must_have_delayed(self):
        write(f'{self.lane}/T2MPFix.ini', '[T2MPFix]\nsend_fix=1\n[qa]\nenable=1\nnet_delay_ms=60\nnet_jitter_ms=30\n'
                                         'net_loss_pct=2\nnet_seed=1\n')
        self._fake_quit({'host'}, '[ 1.0] exit: frames 9, netsim delayed 0 dropped 0; process exit (8 hooks, pinned)\n')
        self.assertFalse(lanes.quit_games('host'))
        self._fake_quit({'host'}, '[ 1.0] exit: frames 9, netsim delayed 481 dropped 5; process exit (8 hooks, pinned)\n')
        self.assertTrue(lanes.quit_games('host'))
        self.assertEqual(lanes.exit_counts('[ 1] exit: frames 9, netsim delayed 481 dropped 5; process exit'), (9, 481, 5))
        self.assertIsNone(lanes.exit_counts('no exit line'))

    def test_crashes(self):
        marker = os.path.join(self.results, '.start')
        write(f'{self.results}/old_run/host_crash.dmp', 'old')
        write(f'{self.results}/lanes/1_client1/crash.dmp', 'old')
        write(marker, '')
        t = os.path.getmtime(marker)
        for p in ('old_run/host_crash.dmp', 'lanes/1_client1/crash.dmp'):
            os.utime(os.path.join(self.results, p), (t - 10, t - 10))
        self.assertTrue(lanes.crashes(marker, self.results))
        write(f'{self.results}/lanes/2_host_2/crash.dmp', 'a failed first attempt')         # kept by a retry's setup
        os.utime(f'{self.results}/lanes/2_host_2/crash.dmp', (t + 5, t + 5))
        self.assertFalse(lanes.crashes(marker, self.results))
        os.remove(f'{self.results}/lanes/2_host_2/crash.dmp')
        write(f'{self.results}/new_run/client1_crash.dmp', 'a run copy')
        os.utime(f'{self.results}/new_run/client1_crash.dmp', (t + 5, t + 5))
        self.assertFalse(lanes.crashes(marker, self.results))

    def test_check_quits(self):
        marker = os.path.join(self.results, '.start')
        write(marker, '')
        t = os.path.getmtime(marker)
        good = '[ 1] exit: frames 9, netsim delayed {} dropped 0; process exit (8 hooks, pinned)\n'
        quit_txt = 'client1: quit after 1.2 s, exit line: process exit\nhost: quit after 0.9 s, exit line: process exit\n'

        def run(name, delayed=5, net=True, quit=quit_txt, state='process exit'):
            d = f'{self.results}/{name}'
            ini = {'net_delay_ms': '60', 'net_jitter_ms': '30'} if net else {}
            write(f'{d}/meta.json', json.dumps({l: {'ini': ini} for l in ('host', 'client1')}))
            for l in ('host', 'client1'):
                write(f'{d}/{l}_T2MPFix.log', good.format(delayed).replace('process exit', state))
            write(f'{d}/quit.txt', quit)
            write(f'{d}/summary.json', '{}')
            for f in os.listdir(d):
                os.utime(f'{d}/{f}', (t + 5, t + 5))
            return d

        self.assertFalse(lanes.check_quits(marker, self.results))                 # no run at all
        a = run('1_fixed_client1_net60-30-2')
        self.assertTrue(lanes.check_quits(marker, self.results))
        for bad in (dict(delayed=0), dict(quit=quit_txt.replace('host: quit', 'host: still running')),
                    dict(quit='client1: not running before the quit\n' + quit_txt.split('\n')[1]), dict(state='UNSAFE: x')):
            b = run('2_fixed_client1', **bad)
            self.assertFalse(lanes.check_quits(marker, self.results), bad)
            shutil.rmtree(b)
        run('3_fixed_client1', delayed=0, net=False)                              # no netsim: delayed 0 is right
        self.assertTrue(lanes.check_quits(marker, self.results))
        m = run('4_mixed', quit='')                                               # the mixed run quits normally too (item 2c)
        self.assertFalse(lanes.check_quits(marker, self.results))
        shutil.rmtree(m)
        run('4_mixed')
        self.assertTrue(lanes.check_quits(marker, self.results))
        os.utime(f'{a}/quit.txt', (t - 5, t - 5)); os.utime(f'{a}/summary.json', (t - 5, t - 5))
        self.assertTrue(lanes.check_quits(marker, self.results))                  # older runs aren't this one's

    def test_check_modes(self):
        self.assertTrue(lanes.check_modes('stock', 'fixed'))
        for bad in ((), ('stock', 'stock'), ('fixed', 'stock', 'fixed'), ('fixde',), ('fixed', '')):
            with self.assertRaises(ValueError, msg=bad):
                lanes.check_modes(*bad)

    def test_qa_refuses_what_the_dll_would_split_or_lose(self):
        sent = lambda: open(f'{self.lane}/qa_cmd.txt').read()
        ok = 'cmd ' + 'x' * 155
        lanes.qa('host', f'{ok}; #' + 'y' * 158 + '; status', wait=False)             # 159 characters: the DLL reads them whole
        self.assertEqual(sent().split(chr(10))[0], ok)
        lanes.qa('host', '; '.join(['wait 1'] * 64 + ['# a comment is not queued']), wait=False)
        before = sent()
        for bad in ('cmd ' + 'x' * 156, '#' + 'y' * 159, 'cmd ' + 'x' * 154 + chr(233), '; '.join(['wait 1'] * 65)):
            with self.assertRaises(ValueError, msg=bad[:20]):
                lanes.qa('host', bad, wait=False)
            self.assertEqual(sent(), before)                                          # nothing written
        c = open(os.path.join(SRC, 'qa.c')).read()                                    # the DLL's own limits
        self.assertIn(f'static char queue[{lanes.QA_LINES}][{lanes.QA_LINE_MAX + 1}];', c)

    def test_parse_netsim_edges(self):
        self.assertEqual(lanes.parse_netsim('1,2,100'), (1, 2, 100, 1))
        self.assertEqual(lanes.parse_netsim('0,0,5'), (0, 0, 5, 1))
        for bad in ('60, 30, 2', ' 60,30,2', '60001,0,0', '0,60001,0', '1,2,3,2147483648', f'1,2,3,{lanes.SEED_MAX + 1}'):
            with self.assertRaises(ValueError, msg=bad):
                lanes.parse_netsim(bad)

    def test_reorder_and_lane_seeds(self):
        self.assertEqual(lanes.parse_netsim('60,30,2', '1'), (60, 30, 2, 1))
        for ok in (None, '', '0'):
            self.assertIsNone(lanes.parse_netsim('', ok))
        for net, bad in (('60,30,2', '2'), ('60,30,2', 'yes'), ('', '1'), (None, '1'), ('0,0,0', '1')):
            with self.assertRaises(ValueError, msg=(net, bad)):
                lanes.parse_netsim(net, bad)
        def ini(lane, **env):
            return lanes.expected_ini('fixed', f'{lane}:idle', env)[2]
        self.assertIn('net_seed=7\n', ini('host', NETSIM='60,30,2,7'))
        self.assertIn('net_seed=1007\n', ini('client1', NETSIM='60,30,2,7'))
        self.assertIn('net_seed=8001\n', ini('client8', NETSIM='60,30,2'))
        self.assertLess(lanes.lane_seed(lanes.SEED_MAX, 'client99'), 2 ** 31)
        self.assertNotIn('net_reorder', ini('host', NETSIM='60,30,2') + ini('host', NETSIM='60,30,2', NET_REORDER='0'))
        self.assertIn('net_loss_pct=2\nnet_seed=1\nnet_reorder=1\n', ini('host', NETSIM='60,30,2', NET_REORDER='1'))
        with self.assertRaises(ValueError):
            ini('host', NET_REORDER='1')
        write(f'{self.lane}/T2MPFix.ini', ini('host', NETSIM='60,30,2', NET_REORDER='1'))
        self.assertTrue(lanes.lane_info('host')['net_reorder'])
        write(f'{self.lane}/T2MPFix.ini', ini('host', NETSIM='60,30,2'))
        self.assertIs(lanes.lane_info('host')['net_reorder'], False)

    def test_seed_and_reorder_edges(self):
        self.assertEqual(lanes.parse_netsim(f'1,2,3,{lanes.SEED_MAX}')[3], lanes.SEED_MAX)
        self.assertEqual(lanes.parse_netsim('1,2,3,2000000000')[3], 2000000000)
        self.assertEqual([lanes.lane_seed(7, l) for l in ('host', 'client10', 'client100')], [7, 10007, 7])
        write(f'{self.lane}/T2MPFix.ini', '[qa]\nnet_reorder=1\n')
        self.assertIs(lanes.lane_info('host')['net_reorder'], False)
        net = 'net_delay_ms=1\nnet_jitter_ms=2\nnet_loss_pct=3\nnet_seed=4\n'
        write(f'{self.lane}/T2MPFix.ini', net + 'net_reorder=0\n')
        self.assertIs(lanes.lane_info('host')['net_reorder'], False)

    def test_netsim_contract_with_the_dll(self):
        main = open(os.path.join(SRC, 'main.c')).read()
        self.assertEqual(tuple(re.findall(r'^\s+NET_HOOK\(\w+, \w+, (\w+)\)', main, re.M)), lanes.NET_HOOKS)
        self.assertIn('logf_("netsim: %s", what)', main)
        # the settings' text: test_netsim.c holds net_describe() to the same two lines
        c_test = open(os.path.join(SRC, '..', 'tests', 'test_netsim.c')).read()
        plain = 'delay 150 ms, jitter +-75 ms, loss 10%, seed 7, in order'
        full = ('delay 150 ms, jitter +-75 ms, loss 10%, seed 7, REORDERED (stress), burst 3000/300 ms 80%, '
                'stall every 7000 ms 500..2000 ms, blackout every 25000 ms 5000 ms')
        self.assertIn(f'"{plain}"', c_test)
        self.assertIn(f'"{full}"', c_test.replace('"\n                     "', ''))
        link = lanes.parse_link('150,75,10,7')
        self.assertEqual(lanes.link_text(link), plain)
        link = lanes.parse_link('150,75,10,7/burst=3000:300:80/stall=7000:500:2000/blackout=25000:5000')
        self.assertEqual(lanes.link_text(dict(link, net_reorder='1')), full)
        lone = 'delay 60 ms, jitter +-0 ms, loss 0%, seed 1, in order, one lost every 100000 ms'
        self.assertIn(f'"{lone}"', c_test)
        self.assertEqual(lanes.link_text(lanes.parse_link('60,0,0/lone=100000')), lone)
        for k in [k for ks in (lanes.NET_BASE, *lanes.NET_OUTAGES.values()) for k in ks]:
            self.assertIn(f'cfg.net.{k[4:]} = GetPrivateProfileIntA("qa", "{k}", {int(k == "net_seed")}, ini);', main)

    def test_outages(self):
        """Refine item 9b: bursts, stalls and blackouts in a NETSIM link."""
        self.assertEqual(lanes.parse_link('60,30,2'), {'net_delay_ms': 60, 'net_jitter_ms': 30, 'net_loss_pct': 2, 'net_seed': 1})
        self.assertEqual(lanes.parse_link('60,30,2,5/blackout=5008:8/burst=4:5:6'),
                         {'net_delay_ms': 60, 'net_jitter_ms': 30, 'net_loss_pct': 2, 'net_seed': 5, 'net_blackout_every_ms': 5008,
                          'net_blackout_ms': 8, 'net_burst_good_ms': 4, 'net_burst_bad_ms': 5, 'net_burst_loss_pct': 6})
        for ok in ('0,0,0/burst=1:1:100', '0,0,0/stall=10:9:9', '0,0,0/stall=10:1:9', '0,0,0/lone=1'):
            self.assertTrue(lanes.link_on(lanes.parse_link(ok)), ok)
            self.assertEqual(lanes.parse_netsim(ok, '' if 'lone' in ok else '1'), (0, 0, 0, 1))         # an outage alone is netsim
        for bad in ('60,30,2/', '60,30,2/burst', '60,30,2/burst=1:2', '60,30,2/burst=1:2:101', '60,30,2/burst=1:2:0',
                    '60,30,2/burst=0:2:9', '60,30,2/burst=1:0:9', '60,30,2/stall=9:3:9', '60,30,2/stall=9:4:3', '60,30,2/stall=9:0:3',
                    '0,0,0/blackout=9:9', '60,30,2/blackout=900:0', '60,30,2/blackout=900:-1', '60,30,2/blackout=900:8:7',
                    '50,0,0/blackout=5059:60', '3000,0,0/blackout=6059:60', '60,30,2/blackout=900:8', '60,30,2/blackout=100000:30001', '60,30,2/stall=40000:1:30001', '60,30,2/blackout=100000000:8',
                    '60,30,2/lag=9:8', '60,0,0/lone=0', '60,0,0/lone=5:5', '60,0,0/lone', '60,30,2/burst=1:2:3/burst=1:2:3', '60,30,2/burst=1:2: 3', '/burst=1:2:3', '60,30/burst=1:2:3'):
            with self.assertRaises(ValueError, msg=bad):
                lanes.parse_netsim(bad)
        self.assertEqual(lanes.parse_link('50,0,0/blackout=5060:60/stall=30001:1:30000')['net_blackout_ms'], 60)
        self.assertEqual(lanes.parse_netsim('60,0,0/lone=5'), (60, 0, 0, 1))
        for net in ('60,0,0/lone=5', '60,0,0@host=60,0,0/lone=5'):
            with self.assertRaises(ValueError, msg='the stress mode has no packets to lose'):
                lanes.parse_netsim(net, '1')
        self.assertFalse(lanes.link_on({}))
        off = 'delay 0 ms, jitter +-0 ms, loss 0%, seed 1, in order'
        self.assertEqual(lanes.link_text({}), off)
        for ini in ({'net_burst_good_ms': '1', 'net_burst_bad_ms': '1'}, {'net_stall_every_ms': '1', 'net_stall_min_ms': '1'}, {'net_stall_every_ms': '9'},
                    {'net_stall_min_ms': '1', 'net_stall_max_ms': '1'}, {'net_blackout_every_ms': '1'},
                    {'net_stall_every_ms': '9', 'net_stall_min_ms': '6', 'net_stall_max_ms': '5'}):
            self.assertEqual(lanes.link_text(ini), off, ini)
            self.assertFalse(lanes.link_on(ini), ini)
        self.assertEqual(lanes.link_text({'net_stall_every_ms': '9', 'net_stall_max_ms': '5'}), off + ', stall every 9 ms 0..5 ms')
        self.assertTrue(lanes.link_text(lanes.parse_link('0,0,0/stall=10:9:9')).endswith(', stall every 10 ms 9..9 ms'))
        self.assertTrue(self._ran_lane(NETSIM='150,75,10,7', log=self.LOG.replace('in order', 'in order ')))
        self._ran_lane()
        self.assertIsNone(lanes.lane_info('host')['net_link'])
        for ini in ({'net_burst_good_ms': '1', 'net_burst_bad_ms': '1'}, {'net_burst_good_ms': '1', 'net_burst_loss_pct': '1'},
                    {'net_burst_bad_ms': '1', 'net_burst_loss_pct': '1'}, {'net_stall_every_ms': '1', 'net_stall_min_ms': '1'},
                    {'net_stall_min_ms': '1', 'net_stall_max_ms': '1'}, {'net_blackout_every_ms': '1'}, {'net_blackout_ms': '1'}, {'net_seed': '5'}):
            self.assertFalse(lanes.net_asked(ini), ini)
        # the ini, the log's line and the lane's meta
        log = self.LOG.replace('in order', 'in order, stall every 7000 ms 500..2000 ms')
        self.assertTrue(self._ran_lane(NETSIM='150,75,10,7/stall=7000:500:2000', log=log))
        self.assertIn('net_stall_every_ms=7000\nnet_stall_min_ms=500\nnet_stall_max_ms=2000\n', open(f'{self.lane}/T2MPFix.ini').read())
        self.assertIn('stall every 7000', lanes.lane_info('host')['net_link'])
        self.assertFalse(self._ran_lane(NETSIM='150,75,10,7/stall=7000:500:2000'))              # the DLL ran without stalls
        self.assertFalse(self._ran_lane(NETSIM='150,75,10,7/stall=7000:500:2001', log=log))
        self.assertFalse(self._ran_lane(NETSIM='150,75,10,7', log=log))                         # stalls nobody asked for
        stall = {'net_stall_every_ms': '9', 'net_stall_max_ms': '5'}
        self.assertTrue(lanes.netsim_problems({'host': (stall, (9, 0, 1))}))                    # a stall delays

    def test_asymmetric_links(self):
        def ini(lane, net, **env):
            return lanes.read_ini_text(lanes.expected_ini('fixed', f'{lane}:idle', dict(env, NETSIM=net))[2])
        net = '20,5,0,7@host=150,75,10/stall=9:1:2@client2=30,0,0,40'
        host, c1, c2 = (ini(l, net) for l in ('host', 'client1', 'client2'))
        self.assertEqual([host[k] for k in lanes.NET_BASE] + [host['net_stall_every_ms']], ['150', '75', '10', '7', '9'])
        self.assertEqual([c1[k] for k in lanes.NET_BASE], ['20', '5', '0', '1007'])       # the first link, no outage of host's
        self.assertNotIn('net_stall_every_ms', c1)
        self.assertEqual([c2[k] for k in lanes.NET_BASE], ['30', '0', '0', '2040'])
        self.assertEqual(ini('host', '20,5,0,7@host=1,2,3/stall=9:1:2')['net_seed'], '7')
        self.assertEqual(lanes.parse_netsim(net), (20, 5, 0, 7))
        clean = ini('client1', '60,30,2@client1=0,0,0', NET_REORDER='1')
        self.assertFalse(lanes.net_asked(clean))                                          # one lane's way clean
        self.assertEqual(lanes.log_problems('[ 1] active: damage_fix link_fix recv_fix send_fix steer_fix\n[ 2] subclassed\n', clean), [])
        self.assertEqual(lanes.parse_netsim('0,0,0@host=1,0,0', '1'), (0, 0, 0, 1))
        for bad in ('60,30,2@', '60,30,2@host', '60,30,2@host=1,2', '60,30,2@client9=1,2,3', '60,30,2@client10=1,2,3', '60,30,2@dromed=1,2,3',
                    '60,30,2@host=1,2,3@host=1,2,3', '@host=1,2,3', '60,30,2@hostx=1,2,3'):
            with self.assertRaises(ValueError, msg=bad):
                lanes.parse_netsim(bad)

    def test_folder_tags(self):
        """run_ab.sh and fm_remote.sh name a net run's folder alike; regress.sh looks for the plain ones."""
        want = {'60,30,2': '60-30-2', '150,75,10,7': '150-75-10-7',
                '60,30,2/stall=7000:500:2000@host=1,2,3': '60-30-2_stall=7000-500-2000_host=1-2-3'}
        for script, var in (('run_ab.sh', 'NETSIM'), ('fm_remote.sh', 'net')):
            text = open(os.path.join(os.path.dirname(os.path.abspath(lanes.__file__)), script)).read()
            line = next(l for l in text.splitlines() if l.startswith('tag='))
            self.assertIn('${tag:+_net$tag}', text)
            for net, tag in want.items():
                r = subprocess.run(['bash', '-uc', line + '\necho "$tag"'], env=dict(os.environ, **{var: net}), capture_output=True, text=True)
                self.assertEqual(r.stdout.strip(), tag, (script, r.stderr))

    def test_expected_ini(self):
        _, _, text = lanes.expected_ini('fixed', 'host:idle', {})
        self.assertIn('send_fix=1\nrecv_fix=1\nsteer_fix=1\nlink_fix=1\n', text)
        self.assertIn('link_fix=0\n', lanes.expected_ini('fixed', 'host:idle', {'LINK': '0'})[2])
        self.assertIn('link_fix=1\n', lanes.expected_ini('stock', 'host:idle', {'LINK': '1'})[2])
        for mode in ('stock', 'send_only', 'recv_only', 'steer_only'):
            self.assertIn('link_fix=0\n', lanes.expected_ini(mode, 'host:idle', {})[2])
        self.assertNotIn('net_', text)
        self.assertIn('steer_fix=0\n', lanes.expected_ini('fixed', 'host:idle', {'STEER': '0'})[2])
        lane, bot, text = lanes.expected_ini('fixed', 'client1:walker:stock', {})      # the mixed run's mover
        self.assertEqual((lane, bot), ('client1', 'walker'))
        self.assertIn('send_fix=0\nrecv_fix=0\nsteer_fix=0\nlink_fix=0\n', text)
        self.assertIn('bot=bot_client1.txt\n', text)
        self.assertIn('net_delay_ms=0\nnet_jitter_ms=0\nnet_loss_pct=5\nnet_seed=1\n',
                      lanes.expected_ini('fixed', 'host:idle', {'NETSIM': '0,0,5'})[2])
        self.assertIn('max_players=8\ndamage_fix=0\n', lanes.expected_ini('stock', 'host:idle', {'MAXP': '8', 'DAMAGE': '0'})[2])
        for lb, env in (('host:idle:stock:x', {}), ('host:', {}), ('host:idle', {'STEER': 'abc'}),
                        ('host:idle', {'MAXP': '65'}), ('host:idle', {'LINK': '2'}), ('host:idle', {'DAMAGE': '2'}), ('host:idle', {'NETSIM': '1,2'})):
            with self.assertRaises(ValueError, msg=(lb, env)):
                lanes.expected_ini('fixed', lb, env)
        with self.assertRaises(KeyError):
            lanes.expected_ini('fixed', 'host:idle:nosuchmode', {})

    def test_log_problems_more(self):
        ini, log = dict(self.NET_INI), self.LOG
        mutants = {
            'same count, other fixes': log.replace('active: send_fix recv_fix', 'active: send_fix max_players'),
            'a hook not MH_OK': log.replace('0x5516e0: MH_OK', '0x5516e0: MH_ERROR_NOT_EXECUTABLE'),
            'MH_Initialize failed': log + '[ 3.0] MH_Initialize failed\n',
            'two netsim lines': log + '[ 3.0] netsim: delay 150 ms, jitter +-75 ms, loss 10%, seed 7, in order\n',
        }
        for name, m in mutants.items():
            self.assertTrue(lanes.log_problems(m, ini), name)
        loss_only = dict(ini, net_delay_ms='0', net_jitter_ms='0')            # loss alone is netsim too
        self.assertTrue(lanes.log_problems(log, loss_only))                     # the line says delay 150: wrong
        self.assertTrue(lanes.log_problems(re.sub(r'.*netsim:.*\n', '', log), loss_only))
        self.assertEqual(lanes.log_problems(log.replace('delay 150 ms, jitter +-75', 'delay 0 ms, jitter +-0'), loss_only), [])

    def test_check_ran_two_lanes(self):
        """Every lane counts, and a log that shows the wrong thing fails the lane even when ini and DLL are right."""
        self._fake_root()
        self._env(KEEP='0')
        c1 = os.path.join(TMP, 'client1')
        shutil.rmtree(c1, ignore_errors=True)
        write(f'{c1}/cam_mod.ini', ';comment\r\n')
        lanes.setup('fixed', 'host:idle', 'client1:walker:stock')
        good_host = '[ 1] active: send_fix recv_fix steer_fix link_fix damage_fix\n[ 2] x subclassed\n'
        good_c1 = '[ 1] active: damage_fix\n[ 2] x subclassed\n'
        write(f'{self.lane}/T2MPFix.log', good_host)
        write(f'{c1}/T2MPFix.log', good_c1)
        self.assertTrue(lanes.check_ran('fixed', 'host:idle', 'client1:walker:stock'))
        write(f'{self.lane}/T2MPFix.log', good_c1)                              # host log shows the stock game
        self.assertFalse(lanes.check_ran('fixed', 'host:idle', 'client1:walker:stock'))
        write(f'{self.lane}/T2MPFix.log', good_host)
        write(f'{c1}/T2MPFix.log', good_host)                                   # the stock mover runs the fixes
        self.assertFalse(lanes.check_ran('fixed', 'host:idle', 'client1:walker:stock'))

    def test_netsim_problems(self):
        net = {'net_delay_ms': '60', 'net_jitter_ms': '30', 'net_loss_pct': '2'}
        self.assertEqual(lanes.netsim_problems({'host': ({}, (9, 0, 0)), 'client1': ({}, None)}), [])     # no netsim
        # the idle peer's lane saw only spawn heartbeats and lost them all: fine while the observer delayed some
        self.assertEqual(lanes.netsim_problems({'host': (net, (9, 400, 9)), 'client1': (net, (9, 0, 3))}), [])
        self.assertTrue(lanes.netsim_problems({'host': (net, (9, 400, 9)), 'client1': (net, (9, 0, 0))}))  # none handled
        self.assertTrue(lanes.netsim_problems({'host': (net, (9, 400, 9)), 'client1': (net, None)}))       # no exit line
        self.assertTrue(lanes.netsim_problems({'host': (net, (9, 0, 2)), 'client1': (net, (9, 0, 3))}))     # nothing delayed
        jitter = {'net_delay_ms': '0', 'net_jitter_ms': '30', 'net_loss_pct': '0'}
        self.assertTrue(lanes.netsim_problems({'host': (jitter, (9, 0, 1))}))
        delay = {'net_delay_ms': '60', 'net_jitter_ms': '0', 'net_loss_pct': '0'}
        self.assertTrue(lanes.netsim_problems({'host': (delay, (9, 0, 1))}))
        loss = {'net_delay_ms': '0', 'net_jitter_ms': '0', 'net_loss_pct': '5'}
        self.assertEqual(lanes.netsim_problems({'host': (loss, (9, 0, 1))}), [])  # loss alone delays nothing

    def test_quit_games_netsim_handled_by_some_lane(self):
        self._fake_root()
        write(f'{self.lane}/T2MPFix.ini', '[qa]\nnet_delay_ms=60\nnet_jitter_ms=0\nnet_loss_pct=0\n')
        self._fake_quit({'host'}, '[ 1.0] exit: frames 9, netsim delayed 0 dropped 2; process exit (8 hooks, pinned)\n')
        self.assertFalse(lanes.quit_games('host'))                              # delay asked, nothing delayed

    def test_marker_mtime_is_not_newer(self):
        marker = os.path.join(self.results, '.start')
        write(marker, '')
        t = os.path.getmtime(marker)
        write(f'{self.results}/lanes/1_host/crash.dmp', 'same second')
        os.utime(f'{self.results}/lanes/1_host/crash.dmp', (t, t))
        self.assertTrue(lanes.crashes(marker, self.results))
        d = f'{self.results}/2_fixed_client1'
        write(f'{d}/quit.txt', 'host: quit after 1 s\nclient1: quit after 1 s\n')
        os.utime(f'{d}/quit.txt', (t, t))
        self.assertFalse(lanes.check_quits(marker, self.results))               # no run newer than the marker
        os.utime(f'{d}/quit.txt', (t + 5, t + 5))                               # a run with quit.txt but no summary counts
        self.assertFalse(lanes.check_quits(marker, self.results))               # ... and fails: it has no logs

    def test_keep0_still_keeps_a_crash(self):
        self._fake_root()
        self._env(KEEP='0')
        write(f'{self.lane}/crash.dmp', 'try 1 crashed')
        write(f'{self.lane}/T2MPFix.log', 'try 1\n')
        lanes.setup('fixed', 'host:idle')
        kept = glob.glob(os.path.join(self.results, 'lanes', '*_host', 'crash.dmp'))
        self.assertEqual(len(kept), 1)

    def test_launch_more(self):
        self.addCleanup(setattr, lanes, 'check_unlocked', lanes.check_unlocked)
        self.addCleanup(setattr, lanes.subprocess, 'Popen', lanes.subprocess.Popen)
        self.addCleanup(setattr, lanes.time, 'sleep', lanes.time.sleep)
        self.addCleanup(setattr, lanes, 'interop_socket', lanes.interop_socket)
        started, envs = [], []
        lanes.check_unlocked = lambda: None
        lanes.subprocess.Popen = lambda *a, **k: (started.append(a), envs.append(k['env']))
        lanes.time.sleep = lambda s: None
        write(f'{TMP}/client1/T2MPFix.log', 'from the last run\n')
        for fn in ('T2MPFix.log',):
            if os.path.exists(f'{self.lane}/{fn}'):
                os.remove(f'{self.lane}/{fn}')
        self.assertFalse(lanes.launch('host', 'client1'))                       # the second lane's old log counts
        self.assertEqual(started, [])
        os.remove(f'{TMP}/client1/T2MPFix.log')
        lanes.interop_socket = lambda: None                                     # no socket without the policy: nothing started
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertFalse(lanes.launch('host'))
        self.assertIn('nothing launched', out.getvalue())
        self.assertEqual(started, [])
        lanes.interop_socket = lambda: '/run/WSL/77_interop'
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertFalse(lanes.launch('host'))                              # no log ever: QA channel not ready
        self.assertIn('did not load our dinput.dll', out.getvalue())
        self.assertEqual(len(started), 1)
        self.assertEqual(envs[0]['WSL_INTEROP'], '/run/WSL/77_interop')         # the game gets the socket that was found
        self.assertEqual(envs[0]['T2_TEST_DIR'], TMP)                           # and the rest of the environment

    def test_interop_socket(self):
        for name in ('dll_search_normal', 'INTEROP_DIR'):
            self.addCleanup(setattr, lanes, name, getattr(lanes, name))
        old = os.environ.get('WSL_INTEROP')
        self.addCleanup(lambda: os.environ.pop('WSL_INTEROP', None) if old is None else os.environ.update(WSL_INTEROP=old))
        lanes.INTEROP_DIR = d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        for pid in (2, 90, 528, 1440):
            write(f'{d}/{pid}_interop', '')
        os.symlink(f'{d}/2_interop', f'{d}/1_interop')
        asked, good = [], set()
        lanes.dll_search_normal = lambda s: (asked.append(s), s in good)[1]
        with contextlib.redirect_stdout(io.StringIO()):
            os.environ['WSL_INTEROP'] = '/x/own'                                # the shell's own is good: no search
            good = {'/x/own', f'{d}/528_interop'}
            self.assertEqual(lanes.interop_socket(), '/x/own')
            self.assertEqual(asked, ['/x/own'])
            asked.clear(); good = {f'{d}/528_interop', f'{d}/90_interop'}       # set, but stale or with the policy: the newest good one
            self.assertEqual(lanes.interop_socket(), f'{d}/528_interop')
            self.assertEqual(asked, ['/x/own', f'{d}/1440_interop', f'{d}/528_interop'])
            asked.clear(); del os.environ['WSL_INTEROP']; good = {''}           # not set, and Windows' default is fine: left alone
            self.assertEqual(lanes.interop_socket(), '')
            asked.clear(); good = set()                                         # none: every one asked once, links left out
            self.assertIsNone(lanes.interop_socket())
            self.assertEqual(asked, [''] + [f'{d}/{p}_interop' for p in (1440, 528, 90, 2)])

    def test_dll_search_normal(self):
        self.addCleanup(setattr, lanes.subprocess, 'run', lanes.subprocess.run)
        def answer(out):
            def run(cmd, **k):
                self.assertEqual(k['env']['WSL_INTEROP'], '/x/s')
                if isinstance(out, Exception):
                    raise out
                return subprocess.CompletedProcess(cmd, 0, stdout=out)
            return run
        for out, want in (('OFF\r\n', True), ('NOTSET\r\n', True), ('ON\r\n', False), ('', False),
                          (subprocess.TimeoutExpired('powershell.exe', 15), False), (OSError('no interop'), False)):
            lanes.subprocess.run = answer(out)
            self.assertEqual(lanes.dll_search_normal('/x/s'), want, out)

    def test_cli_exit_codes(self):
        import subprocess
        here = os.path.dirname(os.path.abspath(__file__))
        env = dict(os.environ, T2_TEST_DIR=TMP)

        def cli(*args):
            return subprocess.run([sys.executable, '-I', os.path.join(here, 'lanes.py'), *args], env=env,
                                  capture_output=True, text=True)
        self.assertEqual(cli('parse_netsim', '150,75,10').returncode, 0)
        r = cli('parse_netsim', '150,75')
        self.assertEqual(r.returncode, 1)
        self.assertIn('FAIL parse_netsim', r.stderr)
        self.assertNotIn('Traceback', r.stderr)
        marker = os.path.join(self.results, '.m')
        write(marker, '')
        self.assertEqual(cli('check_quits', marker).returncode, 1)              # False -> exit 1 (no run in results/)

    def test_launch_refuses_an_old_log(self):
        self.addCleanup(setattr, lanes, 'check_unlocked', lanes.check_unlocked)
        self.addCleanup(setattr, lanes.subprocess, 'Popen', lanes.subprocess.Popen)
        started = []
        lanes.check_unlocked = lambda: None
        lanes.subprocess.Popen = lambda *a, **k: started.append(a)
        write(f'{self.lane}/T2MPFix.log', 'from the last run\n')
        self.assertFalse(lanes.launch('host'))
        self.assertEqual(started, [])

    def test_kill_reports_a_survivor(self):
        for name in ('lane_pids',):
            self.addCleanup(setattr, lanes, name, getattr(lanes, name))
        self.addCleanup(setattr, lanes.subprocess, 'run', lanes.subprocess.run)
        self.addCleanup(setattr, lanes.time, 'sleep', lanes.time.sleep)
        lanes.time.sleep = lambda s: None
        lanes.subprocess.run = lambda *a, **k: None
        lanes.lane_pids = lambda: [4321]
        self.assertFalse(lanes.kill())
        lanes.lane_pids = lambda: []
        self.assertTrue(lanes.kill())


if __name__ == '__main__':
    try:
        unittest.main(verbosity=1)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
