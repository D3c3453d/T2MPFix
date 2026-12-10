"""Offline tests of lanes.py's file helpers (no game, no Windows): python3 -I tools/qa/test_lanes.py

T2_TEST_DIR points at a temporary folder that plays the lanes; nothing outside it is touched except
results/lanes/, which keep_evidence writes to (the test redirects RESULTS too)."""
import json, os, re, shutil, sys, tempfile, unittest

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


if __name__ == '__main__':
    try:
        unittest.main(verbosity=1)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
