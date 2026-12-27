"""Offline tests of the QA shell scripts (no game, no Windows): python3 -I tools/qa/test_scripts.py

Each test runs the real script in a copy of the folder layout in which lanes.py is a stand-in: it is the real lanes.py with every
function that touches a game or Windows replaced by one that notes its call and succeeds, or fails if the test's FAIL names it."""
import os, shutil, subprocess, sys, tempfile, time, unittest

HERE = os.path.dirname(os.path.abspath(__file__))

LANES = '''
import importlib.util, os, sys
E = os.environ
spec = importlib.util.spec_from_file_location('real_lanes', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'real_lanes.py'))
real = importlib.util.module_from_spec(spec)
spec.loader.exec_module(real)
globals().update({k: v for k, v in vars(real).items() if not k.startswith('__')})

def note(name, *a):
    call = ' '.join((name,) + a)
    with open(E['CALLS'], 'a') as f:
        f.write(call + chr(10))
    return not any(p and call.startswith(p) for p in E.get('FAIL', '').split('|'))

def quiet(name):
    return lambda *a: note(name, *a)

for name in ('check_unlocked', 'start_session', 'host_lobby', 'join', 'start', 'shot', 'unfocus', 'wait_ingame', 'kill'):
    globals()[name] = quiet(name)

def setup(mode, *lane_bots):
    with open(TEST + '/mode', 'w') as f:
        f.write(mode)
    return note('setup', mode, *lane_bots)

def fm_sha256(d):
    return 'the fm', []

def lane_info(lane):
    return {'fm': 't2mpfix_test', 'fm_sha256': 'the fm', 'mode': open(TEST + '/mode').read()}

def meta(*a):
    with open(a[-1], 'w') as f:
        f.write('{}')

def launch(*lanes):
    ok = note('launch', *lanes)
    if not ok:
        print('FAIL client1: because of the stand-in')
        return False
    for lane in lanes:
        with open(f'{TEST}/{lane}/T2MPFix.log', 'w') as f:
            f.write('[ 1.0] max_players: 2 players (cap field 4 -> 3)' + chr(10) + '[ 1.0] local-only damage to obj 5' + chr(10)
                    + '[ 2.0] exit: frames 9, netsim delayed 0 dropped 0; process exit (7 hooks, pinned)' + chr(10))
        with open(f'{TEST}/{lane}/T2MPFix_tel.csv', 'w') as f:
            f.write('L,100000.000,1,1,80.0,29.0,-4.8' + chr(10))

def check_ran(mode, *lane_bots):
    ok = note('check_ran', mode, *lane_bots)
    print('host: ' + ('ran as asked' if ok else 'FAIL not the build asked for'))
    return ok

def qa(lane, cmds, wait=True):
    note('qa', lane, cmds)
    with open(f'{TEST}/{lane}/qa_status.txt', 'w') as f:
        f.write('sim 5000' + chr(10) + 'local_player 0' + chr(10))
    return 'sim 5000' + chr(10)

def quit_games(*lanes):
    ok = note('quit_games', *lanes)
    for lane in lanes:
        print(f'{lane}: ' + ('quit after 1.0 s' if ok else 'still running after 15.0 s') + ', exit line: process exit')
    return ok

if __name__ == '__main__':
    try:
        r = globals()[sys.argv[1]](*sys.argv[2:])
    except (KeyError, ValueError) as e:
        sys.exit(f'FAIL {sys.argv[1]}: {e!r}')
    if isinstance(r, str):
        print(r)
    sys.exit(1 if r is False else 0)
'''
ANALYZE = '''
import os, sys
def load(path):   # players.sh: one remote player in every second of the last minute
    return [(100000.0,)], [{'obj': 2, 't': 40000.0 + 500 * i} for i in range(0 if 'nobody' in os.environ['FAIL'] else 120)], [], [], []
if __name__ == '__main__':
    with open(os.environ['CALLS'], 'a') as f:
        f.write('analyze ' + sys.argv[1] + chr(10))
    with open(sys.argv[sys.argv.index('--json') + 1], 'w') as f:
        f.write('{}')
    sys.exit(1 if 'analyze' in os.environ['FAIL'] else 0)
'''
BARS = '''
import os, sys
ok = os.path.exists(sys.argv[2])
print('PASS' if ok else 'FAIL', sys.argv[3], sys.argv[2])
sys.exit(0 if ok else 1)
'''
TESTMAP = '''
import os, sys
with open(os.environ['CALLS'], 'a') as f:
    f.write('testmap ' + ' '.join(sys.argv[2:]) + chr(10))
with open('results/testmap_x.json', 'w') as f:
    f.write('{}')
print('1/1 targets pass; results/testmap_x.json')
'''
GEN = '''
import os, shutil, sys
if '--out' in sys.argv:
    shutil.copy(sys.argv[sys.argv.index('--template') + 1].replace('tmpl_tex.mis', 'zones.json'), sys.argv[sys.argv.index('--out') + 1])
'''


def write(path, text, mode=0o644):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        f.write(text)
    os.chmod(path, mode)


class Scripts(unittest.TestCase):
    def setUp(self):
        self.ws = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.ws, True)
        root = f'{self.ws}/repos/mod'
        self.qa, self.lanes, self.calls = f'{root}/tools/qa', f'{self.ws}/lanes', f'{self.ws}/calls'
        os.makedirs(f'{self.qa}/results')
        for f in os.listdir(HERE):
            if f.endswith('.sh'):
                shutil.copy(f'{HERE}/{f}', f'{self.qa}/{f}')
        shutil.copy(f'{HERE}/lanes.py', f'{self.qa}/real_lanes.py')
        for f, text in (('lanes.py', LANES), ('analyze.py', ANALYZE), ('bars.py', BARS), ('testmap.py', TESTMAP), ('fm_table.py', ''),
                        ('test_analyze.py', ''), ('test_lanes.py', ''), ('test_scripts.py', ''), ('test_bars.py', ''), ('test_fm_table.py', ''),
                        ('bots/walker.txt', ''), ('bots/idle.txt', ''), ('../testmap/gen.py', GEN), ('../testmap/test_testmap.py', 'print("OK")'),
                        ('../../mod/build/dinput.dll', 'dll')):
            write(f'{self.qa}/{f}', text)
        for lane in ('host', 'client1', 'client2'):
            write(f'{self.lanes}/{lane}/USER.CFG', ';starting_mission 15')
            write(f'{self.lanes}/{lane}/cam_mod.ini', ';fm x')
        fm = f'{self.ws}/local/testmap/t2mpfix_test'
        write(f'{fm}/miss1.mis', 'm'); write(f'{fm}/miss2.mis', 'm')
        write(f'{fm}/SHA256SUMS', subprocess.run(['sha256sum', 'miss1.mis', 'miss2.mis'], cwd=fm, capture_output=True, text=True).stdout)
        write(f'{self.ws}/local/testmap/build/zones.json', '{}')
        write(f'{self.ws}/local/testmap/build/tmpl_tex.mis', '')
        for tool, text in (('sleep', 'echo "sleep $*" >> "$CALLS"'), ('make', ''), ('powershell.exe', 'echo 9000')):
            write(f'{self.ws}/bin/{tool}', '#!/bin/sh' + chr(10) + text + chr(10), 0o755)

    def run_sh(self, script, *args, fail='', **env):
        """(exit code, output, the calls) of one script run; fail: '|'-separated beginnings of the calls that fail."""
        if os.path.exists(self.calls):
            os.remove(self.calls)
        e = {k: v for k, v in os.environ.items() if k not in ('SKIP_LAVA', 'SKIP_OFFLINE', 'MODE', 'NETSIM', 'NET_REORDER', 'BOT', 'MOVER',
                                                              'STEER', 'LINK', 'ZONES', 'MAXP', 'TESTMAP_MUTANT', 'T2_WORKSPACE')}
        e.update(T2_TEST_DIR=self.lanes, CALLS=self.calls, FAIL=fail, PATH=f'{self.ws}/bin:{os.environ["PATH"]}', **env)
        r = subprocess.run(['bash', f'{self.qa}/{script}', *args], env=e, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                           timeout=60)
        if not os.path.exists(self.calls):
            return r.returncode, r.stdout, []
        with open(self.calls) as f:
            return r.returncode, r.stdout, f.read().splitlines()

    def count(self, calls, name):
        return sum(c.split()[0] == name for c in calls)

    # run_ab.sh, fm_remote.sh
    def test_a_good_run_passes(self):
        for script, args in (('run_ab.sh', ('0', 'stock', 'fixed')), ('fm_remote.sh', ('stock', 'fixed'))):
            code, out, calls = self.run_sh(script, *args)
            self.assertEqual((code, 'FAIL' in out), (0, False), out)
            if script == 'run_ab.sh':
                self.assertEqual(calls.count('sleep 0'), 2, calls)
            self.assertEqual([self.count(calls, c) for c in ('launch', 'start_session', 'quit_games', 'analyze')], [2, 2, 2, 2], calls)

    def test_bad_modes_touch_no_lane(self):
        for script, first in (('run_ab.sh', ('0',)), ('fm_remote.sh', ())):
            for modes in ((), ('stock', 'stock'), ('fixde',)):
                code, out, calls = self.run_sh(script, *first, *modes)
                self.assertNotEqual(code, 0, (script, modes, out))
                self.assertEqual([c for c in calls if c != 'check_unlocked'], [], (script, modes))

    def test_run_ab_needs_a_duration(self):
        for args in (('stock', 'fixed'), ('1x', 'fixed'), ('-5', 'fixed'), ('', 'fixed'), ()):
            code, out, calls = self.run_sh('run_ab.sh', *args)
            self.assertNotEqual(code, 0, (args, out))
            self.assertEqual(calls, [], args)
        code, out, calls = self.run_sh('run_ab.sh', '2.5', 'fixed')
        self.assertEqual((code, calls.count('sleep 2.5')), (0, 1), out)

    def test_no_numbers_from_the_run(self):
        for script, first in (('run_ab.sh', ('0',)), ('fm_remote.sh', ())):
            code, out, _ = self.run_sh(script, *first, 'fixed', fail='analyze')
            self.assertEqual((code, 'FAIL fixed: analyze.py' in out), (1, True), out)

    def test_a_failed_launch_ends_that_mode(self):
        for script, first in (('run_ab.sh', ('0',)), ('fm_remote.sh', ())):
            code, out, calls = self.run_sh(script, *first, 'fixed', fail='launch')
            self.assertEqual(code, 1, out)
            self.assertIn('because of the stand-in', out)                      # launch's reason
            self.assertEqual(self.count(calls, 'launch'), 1, calls)            # not tried again
            self.assertEqual([self.count(calls, c) for c in ('start_session', 'analyze', 'testmap')], [0, 0, 0], calls)
            self.assertIn('kill', calls[calls.index('launch host client1') + 1:][0], calls)   # a game that did start is ended first

    def test_a_lane_that_ran_something_else_gives_no_numbers(self):
        for script, first in (('run_ab.sh', ('0',)), ('fm_remote.sh', ())):
            code, out, calls = self.run_sh(script, *first, 'fixed', fail='check_ran')
            self.assertEqual(code, 1, out)
            self.assertIn('not the build asked for', out)
            self.assertEqual([self.count(calls, c) for c in ('launch', 'start_session', 'analyze', 'testmap')], [1, 0, 0, 0], calls)

    def test_a_session_that_never_starts(self):
        for script, first in (('run_ab.sh', ('0',)), ('fm_remote.sh', ())):
            code, out, calls = self.run_sh(script, *first, 'fixed', fail='wait_ingame')
            self.assertEqual((code, self.count(calls, 'launch'), self.count(calls, 'analyze')), (1, 2, 0), out)
            self.assertIn('session did not start', out)
            self.assertIn('kill', calls[len(calls) - 1 - calls[::-1].index('wait_ingame host client1 ' + ('60' if first else '90')):])

    # testmap.sh
    def test_testmap_whole_check(self):
        for args in ((), ('--shots',)):
            code, out, calls = self.run_sh('testmap.sh', *args)
            self.assertEqual((code, out.splitlines()[-1]), (0, 'testmap.sh: ALL PASS'), out)
            self.assertEqual((self.count(calls, 'launch'), self.count(calls, 'quit_games')), (3, 3), calls)

    def test_testmap_part_of_the_check_is_no_all_pass(self):
        for args, env, left_out in ((('--zones', 'D'), {}, '--zones D'), ((), {'SKIP_LAVA': '1'}, 'lava'), ((), {'SKIP_OFFLINE': '1'}, 'offline'),
                                    (('--damage-fix', '0'), {}, '--damage-fix 0'), (('--zone=D',), {}, '--zone=D'), (('--sh',), {}, '--sh')):
            code, out, _ = self.run_sh('testmap.sh', *args, **env)
            last = out.splitlines()[-1]
            self.assertNotIn('ALL PASS', out)
            self.assertIn('PARTIAL', last)
            self.assertIn(left_out, last)
            self.assertEqual(code, 0, out)
            code, out, _ = self.run_sh('testmap.sh', *args, fail='setup stock host:idle', **env)
            self.assertEqual((code, out.splitlines()[-1]), (1, 'testmap.sh: FAIL'), out)

    def test_testmap_offline_failure_stops_before_the_game(self):
        for f in ('test_scripts.py', 'test_lanes.py', 'test_analyze.py'):
            write(f'{self.qa}/{f}', 'import sys; sys.exit(1)')
            code, out, calls = self.run_sh('testmap.sh')
            self.assertEqual((code, self.count(calls, 'launch')), (1, 0), out)
            self.assertIn(f'FAIL {f}', out)
            write(f'{self.qa}/{f}', '')

    def test_testmap_failed_launch(self):
        code, out, calls = self.run_sh('testmap.sh', fail='launch')
        self.assertEqual((code, self.count(calls, 'check_ran'), self.count(calls, 'testmap')), (1, 0, 0), out)
        self.assertIn('because of the stand-in', out)

    def test_testmap_quit_that_is_not_normal(self):
        code, out, _ = self.run_sh('testmap.sh', fail='quit_games')
        self.assertEqual((code, out.splitlines()[-1]), (1, 'testmap.sh: FAIL'), out)

    # regress.sh
    def test_regress_passes(self):
        code, out, calls = self.run_sh('regress.sh')
        self.assertEqual((code, out.splitlines()[-1]), (0, 'ALL PASS'), out)
        self.assertEqual(self.count(calls, 'launch'), self.count(calls, 'quit_games'), calls)      # the mixed run too
        self.assertIn('8 runs, 16 logs', out)
        self.assertIn('PASS mixed', out)
        self.assertEqual(calls.count('sleep 70'), 8, calls)

    def test_regress_never_judges_an_older_run(self):
        for name in ('stock_client1', 'fixed_client1', 'fixed_client1_net60-30-2', 'fixed_client1_net150-75-10-7', 'send_only_client1',
                     'recv_only_client1', 'steer_only_client1', 'mixed'):
            d = f'{self.qa}/results/20200101_000000_{name}'
            write(f'{d}/summary.json', '{}')
            for p in (f'{d}/summary.json', d):
                os.utime(p, (time.time() - 1000,) * 2)
        with open(f'{self.qa}/run_ab.sh') as f:
            run_ab = f.read()
        for text in ('exit 1', run_ab):                                       # without and with a folder of its own
            write(f'{self.qa}/run_ab.sh', text, 0o755)
            code, out, _ = self.run_sh('regress.sh', fail='launch')
            self.assertEqual((code, out.splitlines()[-1]), (1, 'SOME FAILED'), out)
            self.assertNotIn('20200101', out)
            self.assertNotIn('PASS ', out)

    def test_regress_mixed_run_that_fails(self):
        for fail in ('setup fixed host:idle client1:walker:stock', 'check_ran fixed host:idle client1:walker:stock'):
            code, out, calls = self.run_sh('regress.sh', fail=fail)
            self.assertEqual((code, out.splitlines()[-1]), (1, 'SOME FAILED'), out)
            self.assertIn('FAIL mixed', out)
            self.assertNotIn('PASS mixed', out)
        code, out, calls = self.run_sh('regress.sh', fail='wait_ingame')
        self.assertEqual((code, self.count(calls, 'analyze')), (1, 0), out)
        self.assertIn('FAIL mixed', out)
        self.assertNotIn('PASS', out)

    # lava.sh, players.sh
    def test_players_without_the_others(self):
        code, out, _ = self.run_sh('players.sh', '2', 'client2', fail='nobody')
        self.assertEqual((code, out.splitlines()[-1]), (1, 'FAIL players=2 max_players=2 extra=client2'), out)

    def test_lava_and_players_quit_normally(self):
        for script, args in (('lava.sh', ('1',)), ('players.sh', ('2', 'client2'))):
            code, out, calls = self.run_sh(script, *args)
            self.assertEqual((code, 'FAIL' in out), (0, False), out)
            self.assertEqual(self.count(calls, 'quit_games'), 1, calls)
            code, out, calls = self.run_sh(script, *args, fail='quit_games')
            self.assertEqual(code, 1, out)
            self.assertIn('quit', [l for l in out.splitlines() if 'FAIL' in l][0])
            self.assertNotIn('PASS', out)


if __name__ == '__main__':
    unittest.main()
